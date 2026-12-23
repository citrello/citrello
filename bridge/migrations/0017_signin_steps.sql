-- Where a sign-in code was asked for (web, word, desktop, or the connector's AI), when, and whether the email went
-- out: to see where people stop. Kept with the code, so deleted with it (about a day later).
ALTER TABLE login_codes ADD COLUMN place TEXT;
ALTER TABLE login_codes ADD COLUMN sent_at INTEGER;
ALTER TABLE login_codes ADD COLUMN email_ok INTEGER;
