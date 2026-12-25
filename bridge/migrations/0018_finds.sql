-- "Find another reference" paid once: the person's library first, then open-access papers in up to two rounds. Each row
-- lets the same sentence be judged again a few times without paying again. Only a fingerprint of the sentence is kept,
-- and rows older than a day are deleted when new ones are made.
CREATE TABLE finds (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  at INTEGER NOT NULL,
  claim_hash TEXT NOT NULL,
  left INTEGER NOT NULL          -- how many more times Claude may read papers for it
);
CREATE INDEX finds_user ON finds (user_id, at);
