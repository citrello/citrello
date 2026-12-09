-- Small values the Worker keeps between requests (e.g. the last good answer about the latest release, served when
-- GitHub refuses: unauthenticated requests from Cloudflare's shared addresses hit GitHub's hourly limit)
CREATE TABLE kv (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL,
  at INTEGER NOT NULL
);
