-- How much of each outside service Citrello's server uses per day (6 Dec 2026), for the dashboard's capacity section:
-- 'email' (Resend), 'claude_calls' / 'claude_in_tokens' / 'claude_out_tokens' (Anthropic), 'unpaywall', 'doi_org',
-- 'cloud_save' / 'bib_save' (R2 writes), 'mcp_request'. Counts only: nothing about who or what.
CREATE TABLE usage_counts (
  day TEXT NOT NULL,
  what TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, what)
);
