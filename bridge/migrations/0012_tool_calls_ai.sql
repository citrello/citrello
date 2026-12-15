-- Connector tool calls per day and per AI (15 Dec 2026), counted without who made them: which AI app asked
-- ('chatgpt', 'claude' or 'other', from the OAuth client the AI registered: its name and redirect address).
CREATE TABLE tool_calls_ai (
  day TEXT NOT NULL,
  ai TEXT NOT NULL,
  tool TEXT NOT NULL,
  outcome TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, ai, tool, outcome)
);
