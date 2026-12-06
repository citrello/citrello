-- Activity for the dashboard (6 Dec 2026). No content, no search words, no tool arguments are stored.
-- Which days an account used Citrello, and from where: 'ai' (Claude or ChatGPT through the connector), 'web', 'desktop', 'word'.
CREATE TABLE activity_days (
  day TEXT NOT NULL,          -- YYYY-MM-DD (UTC)
  user_id TEXT NOT NULL,
  via TEXT NOT NULL,
  PRIMARY KEY (day, user_id, via)
);
CREATE INDEX activity_days_user ON activity_days (user_id, day);

-- Connector tool calls per day, counted without who made them. outcome: 'ok' / 'error' (answered by an open Citrello),
-- 'cloud' / 'cloud_error' (answered from the cloud copy, src/offline.js), 'closed' (nothing open, couldn't answer).
CREATE TABLE tool_calls (
  day TEXT NOT NULL,
  tool TEXT NOT NULL,
  outcome TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, tool, outcome)
);

-- Citrello open right now: set while the app or a web-app tab keeps its connection to the bridge.
ALTER TABLE devices ADD COLUMN online_since INTEGER;
