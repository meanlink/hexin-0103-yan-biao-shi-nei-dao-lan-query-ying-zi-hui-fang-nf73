CREATE TABLE IF NOT EXISTS passageways (
  passage TEXT PRIMARY KEY,
  campus TEXT NOT NULL,
  segment TEXT NOT NULL,
  width_cm INTEGER NOT NULL CHECK(width_cm>0),
  stairs INTEGER NOT NULL CHECK(stairs IN (0,1)),
  lift INTEGER NOT NULL CHECK(lift IN (0,1)),
  checked INTEGER NOT NULL,
  expires INTEGER NOT NULL CHECK(expires>checked),
  revision INTEGER NOT NULL,
  closed INTEGER NOT NULL CHECK(closed IN (0,1))
);
CREATE TABLE IF NOT EXISTS constraint_events (
  passage TEXT NOT NULL REFERENCES passageways(passage),
  revision INTEGER NOT NULL,
  at INTEGER NOT NULL,
  note TEXT NOT NULL,
  PRIMARY KEY(passage,revision)
);
