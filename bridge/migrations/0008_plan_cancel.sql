-- A plan the person cancelled keeps working until the paid month (or year) ends: remember that it won't renew
ALTER TABLE users ADD COLUMN plan_cancel INTEGER NOT NULL DEFAULT 0;
