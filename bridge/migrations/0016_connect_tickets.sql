-- The connecting page (/authorize): someone who has just signed in there gets two single-use tickets, valid for ten
-- minutes. 'allow' finishes the connection when they press the button; 'app' signs them in to the web app it opens.
CREATE TABLE connect_tickets (
  token_hash TEXT PRIMARY KEY,
  kind TEXT NOT NULL,                        -- 'allow' or 'app'
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  client_id TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX connect_tickets_user ON connect_tickets(user_id);
