-- Why connector requests failed, as a fixed reason (src/activity.js errorKind), never the error's text: messages can
-- hold file names or reference titles
CREATE TABLE tool_errors (
  day TEXT NOT NULL,
  tool TEXT NOT NULL,
  kind TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, tool, kind)
);
