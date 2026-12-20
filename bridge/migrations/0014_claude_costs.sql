-- What each Claude call cost, per account (for the dashboard's money view): the model that answered, its tokens,
-- web searches, and the cost in millionths of a US dollar at the list price
CREATE TABLE claude_costs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  at INTEGER NOT NULL,
  what TEXT NOT NULL,           -- "claim check", "library find", "paper card", "web find"
  model TEXT,
  in_tokens INTEGER NOT NULL DEFAULT 0,
  out_tokens INTEGER NOT NULL DEFAULT 0,
  searches INTEGER NOT NULL DEFAULT 0,
  cost_micro INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX claude_costs_user ON claude_costs (user_id, at);
CREATE INDEX claude_costs_at ON claude_costs (at);
